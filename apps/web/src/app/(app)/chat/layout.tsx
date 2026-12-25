import { ChatSidebar } from "@/features/chat/chat-sidebar";

export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-6 md:flex-row">
      <ChatSidebar />
      <section className="min-w-0 flex-1">{children}</section>
    </div>
  );
}
