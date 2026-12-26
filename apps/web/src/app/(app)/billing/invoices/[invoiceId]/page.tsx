"use client";

import { useParams } from "next/navigation";
import { InvoiceView } from "@/features/billing/invoice";

export default function Page() {
  const { invoiceId } = useParams<{ invoiceId: string }>();
  return <InvoiceView key={invoiceId} id={invoiceId} />;
}
