import type { Metadata } from "next";
import { NewChatView } from "@/features/chat/new-chat";

export const metadata: Metadata = { title: "Chat" };

export default function Page() {
  return <NewChatView />;
}
