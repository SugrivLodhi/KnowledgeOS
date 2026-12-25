"use client";

import { useParams } from "next/navigation";
import { KnowledgeBaseView } from "@/features/knowledge/kb-detail";

export default function Page() {
  const { kbId } = useParams<{ kbId: string }>();
  return <KnowledgeBaseView key={kbId} id={kbId} />;
}
