"use client";

import { useParams } from "next/navigation";
import { ConversationView } from "@/features/chat/conversation";

export default function Page() {
  const { conversationId } = useParams<{ conversationId: string }>();
  return <ConversationView key={conversationId} id={conversationId} />;
}
