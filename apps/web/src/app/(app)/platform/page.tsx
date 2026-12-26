import type { Metadata } from "next";
import { PlatformView } from "@/features/billing/platform";

export const metadata: Metadata = { title: "Platform console" };

export default function Page() {
  return <PlatformView />;
}
