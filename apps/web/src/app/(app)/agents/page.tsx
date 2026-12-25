import type { Metadata } from "next";
import { AgentRunsView } from "@/features/agents/agents";

export const metadata: Metadata = { title: "Agent runs" };

export default function Page() {
  return <AgentRunsView />;
}
