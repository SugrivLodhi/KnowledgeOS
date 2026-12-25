import type { Metadata } from "next";
import { AssistantsView } from "@/features/assistants/assistants";

export const metadata: Metadata = { title: "Assistants" };

export default function Page() {
  return <AssistantsView />;
}
