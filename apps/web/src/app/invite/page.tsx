import type { Metadata } from "next";
import { AcceptInvite } from "@/components/auth/accept-invite";
import { AuthCard } from "@/components/auth/auth-card";

export const metadata: Metadata = { title: "Join organization" };

export default function InvitePage() {
  return (
    <AuthCard title="You've been invited" subtitle="Join an organization on KnowledgeOS">
      <AcceptInvite />
    </AuthCard>
  );
}
