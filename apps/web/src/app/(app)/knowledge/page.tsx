import type { Metadata } from "next";
import { KnowledgeListView } from "@/features/knowledge/kb-list";

export const metadata: Metadata = { title: "Knowledge" };

export default function Page() {
  return <KnowledgeListView />;
}
