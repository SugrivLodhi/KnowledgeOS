"use client";

import { useMutation } from "@tanstack/react-query";
import { Building2, CreditCard, FlaskConical, Smartphone } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import type { Checkout, Subscription } from "@/lib/types";
import { cn } from "@/lib/utils";
import { formatPaise } from "./money";

type Method = "card" | "upi" | "netbanking";
interface PaySuccess {
  razorpay_payment_id: string;
  razorpay_order_id: string;
  razorpay_signature: string;
}
interface PayFailure {
  error: { code: string; description: string; reason: string };
}

const METHODS: { id: Method; label: string; icon: typeof CreditCard; detail: string }[] = [
  { id: "card", label: "Card", icon: CreditCard, detail: "Test card 4111 1111 1111 1111 · 12/30 · CVV 123" },
  { id: "upi", label: "UPI", icon: Smartphone, detail: "Test VPA success@razorpay" },
  { id: "netbanking", label: "Netbanking", icon: Building2, detail: "Test bank (no redirect)" },
];

/**
 * Stand-in for the Razorpay Checkout popup. Real Checkout would collect payment details and hand the
 * page `razorpay_payment_id / order_id / signature`; here the server's mock gateway produces exactly
 * those, and the page then calls the same /checkout/verify a real integration would.
 */
export function MockCheckoutDialog({
  checkout,
  onClose,
  onPaid,
}: {
  checkout: Checkout | null;
  onClose: () => void;
  onPaid: (sub: Subscription) => void;
}) {
  const [method, setMethod] = useState<Method>("card");
  const [failure, setFailure] = useState<string | null>(null);
  const pay = useMutation({
    mutationFn: async (outcome: "success" | "failure") => {
      const res = await api<PaySuccess | PayFailure>("/billing/mock-razorpay/pay", {
        method: "POST",
        body: { razorpay_order_id: checkout!.gateway_order_id, method, outcome },
      });
      if ("error" in res) return { ok: false as const, failed: res.error.description };
      const sub = await api<Subscription>("/billing/checkout/verify", { method: "POST", body: res });
      return { ok: true as const, sub };
    },
    onMutate: () => setFailure(null),
    onSuccess: (r) => {
      if (r.ok) onPaid(r.sub);
      else setFailure(r.failed);
    },
  });
  const b = checkout?.breakdown;
  return (
    <Dialog open={!!checkout} onOpenChange={(open) => !open && !pay.isPending && onClose()}>
      {checkout && b && (
        <DialogContent
          title={`Pay for ${checkout.plan.name} (${checkout.billing_cycle})`}
          description="Simulated Razorpay Checkout: no real payment is made."
        >
          <div className="flex items-center gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs">
            <FlaskConical className="size-4 shrink-0 text-amber-600" aria-hidden />
            <span>
              <strong>TEST MODE (simulated).</strong> Order <code>{checkout.gateway_order_id}</code>, key{" "}
              <code>{checkout.key_id}</code>. Nothing is sent to Razorpay and no money moves.
            </span>
          </div>
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
            <dt>{checkout.plan.name} plan</dt>
            <dd className="text-right tabular-nums">{formatPaise(b.subtotal_paise)}</dd>
            {b.credit_paise > 0 && (
              <>
                <dt>Credit for unused time</dt>
                <dd className="text-right tabular-nums">−{formatPaise(b.credit_paise)}</dd>
              </>
            )}
            <dt>GST ({b.gst_percent}%)</dt>
            <dd className="text-right tabular-nums">{formatPaise(b.tax_paise)}</dd>
            <dt className="border-t pt-1 font-semibold">Total</dt>
            <dd className="border-t pt-1 text-right font-semibold tabular-nums">
              {formatPaise(b.total_paise)}
            </dd>
          </dl>
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Payment method</legend>
            <div role="radiogroup" aria-label="Payment method" className="grid grid-cols-3 gap-2">
              {METHODS.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  role="radio"
                  aria-checked={method === m.id}
                  onClick={() => setMethod(m.id)}
                  className={cn(
                    "flex flex-col items-center gap-1 rounded-md border p-2 text-xs",
                    method === m.id ? "border-primary bg-primary/5 font-medium" : "hover:bg-accent",
                  )}
                >
                  <m.icon className="size-4" aria-hidden />
                  {m.label}
                </button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">{METHODS.find((m) => m.id === method)?.detail}</p>
          </fieldset>
          <p className="text-xs text-muted-foreground">Paying as {checkout.prefill.email}</p>
          {failure && (
            <p role="alert" className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {failure}. You can try again.
            </p>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button
              variant="outline"
              disabled={pay.isPending}
              onClick={() => pay.mutate("failure")}
              title="The mock gateway declines this payment"
            >
              Simulate failure
            </Button>
            <Button loading={pay.isPending} onClick={() => pay.mutate("success")}>
              Pay {formatPaise(b.total_paise)}
            </Button>
          </div>
        </DialogContent>
      )}
    </Dialog>
  );
}
