"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api";
import { signUp } from "@/lib/auth";
import { safeNext } from "./login-form";

export const registerSchema = z.object({
  full_name: z.string().trim().min(1, "Your name is required").max(200),
  email: z.email("Enter a valid email"),
  password: z
    .string()
    .min(10, "Use at least 10 characters")
    .max(128)
    .regex(/[A-Z]/, "Include an uppercase letter")
    .regex(/[0-9]/, "Include a number"),
  organization_name: z.string().trim().max(200).optional(),
});
type Values = z.infer<typeof registerSchema>;

export function RegisterForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError: setFieldError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(registerSchema) });

  const onSubmit = async (values: Values) => {
    setError(null);
    try {
      await signUp({ ...values, organization_name: values.organization_name || undefined });
      router.replace(safeNext(params.get("next")));
    } catch (e) {
      if (e instanceof ApiError) {
        const fields = e.fieldErrors();
        for (const [k, msg] of Object.entries(fields)) {
          if (k in registerSchema.shape) setFieldError(k as keyof Values, { message: msg });
        }
        setError(e.code === "email_taken" ? "An account with this email already exists." : e.message);
      } else setError("Registration failed");
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="grid gap-4" noValidate>
      {error && (
        <p role="alert" className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}
      <Field label="Full name" htmlFor="full_name" error={errors.full_name?.message}>
        <Input
          id="full_name"
          autoComplete="name"
          aria-invalid={!!errors.full_name}
          {...register("full_name")}
        />
      </Field>
      <Field label="Work email" htmlFor="email" error={errors.email?.message}>
        <Input
          id="email"
          type="email"
          autoComplete="email"
          aria-invalid={!!errors.email}
          {...register("email")}
        />
      </Field>
      <Field
        label="Password"
        htmlFor="password"
        error={errors.password?.message}
        hint="At least 10 characters, including an uppercase letter and a number."
      >
        <Input
          id="password"
          type="password"
          autoComplete="new-password"
          aria-invalid={!!errors.password}
          {...register("password")}
        />
      </Field>
      <Field
        label="Organization name"
        htmlFor="organization_name"
        error={errors.organization_name?.message}
        hint="Optional. You can rename it later."
      >
        <Input id="organization_name" autoComplete="organization" {...register("organization_name")} />
      </Field>
      <Button type="submit" loading={isSubmitting}>
        Create account
      </Button>
      <p className="text-center text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link className="font-medium text-primary hover:underline" href="/login">
          Sign in
        </Link>
      </p>
    </form>
  );
}
