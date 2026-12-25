"use client";

import { useParams } from "next/navigation";
import { AgentRunView } from "@/features/agents/agents";

export default function Page() {
  const { runId } = useParams<{ runId: string }>();
  return <AgentRunView key={runId} id={runId} />;
}
