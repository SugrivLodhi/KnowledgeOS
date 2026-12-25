import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthCard } from "@/components/auth/auth-card";
import { LoginForm } from "@/components/auth/login-form";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <AuthCard title="Sign in to KnowledgeOS" subtitle="Your organization's knowledge and agents">
      <Suspense>
        <LoginForm />
      </Suspense>
    </AuthCard>
  );
}
