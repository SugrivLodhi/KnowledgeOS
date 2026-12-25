import type { Metadata } from "next";
import { AdminView } from "@/features/org/admin";

export const metadata: Metadata = { title: "Usage & activity" };

export default function Page() {
  return <AdminView />;
}
