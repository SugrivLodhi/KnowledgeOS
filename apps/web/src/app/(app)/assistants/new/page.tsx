import type { Metadata } from "next";
import { NewAssistantView } from "@/features/assistants/assistants";

export const metadata: Metadata = { title: "New assistant" };

export default function Page() {
  return <NewAssistantView />;
}
