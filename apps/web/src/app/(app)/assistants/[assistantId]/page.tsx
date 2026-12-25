"use client";

import { useParams } from "next/navigation";
import { EditAssistantView } from "@/features/assistants/assistants";

export default function Page() {
  const { assistantId } = useParams<{ assistantId: string }>();
  return <EditAssistantView key={assistantId} id={assistantId} />;
}
