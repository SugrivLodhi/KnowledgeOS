import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthCard } from "@/components/auth/auth-card";
import { RegisterForm } from "@/components/auth/register-form";

export const metadata: Metadata = { title: "Create account" };

export default function RegisterPage() {
  return (
    <AuthCard title="Create your account" subtitle="A new organization is created for you">
      <Suspense>
        <RegisterForm />
      </Suspense>
    </AuthCard>
  );
}
