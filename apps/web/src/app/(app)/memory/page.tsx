import type { Metadata } from "next";
import { MemoryView } from "@/features/org/memory";

export const metadata: Metadata = { title: "Memory" };

export default function Page() {
  return <MemoryView />;
}
