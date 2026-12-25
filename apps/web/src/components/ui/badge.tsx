import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium",
  {
    variants: {
      variant: {
        default: "border-transparent bg-primary/10 text-primary",
        secondary: "border-transparent bg-secondary text-secondary-foreground",
        success: "border-transparent bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
        warning: "border-transparent bg-amber-500/15 text-amber-700 dark:text-amber-400",
        destructive: "border-transparent bg-destructive/15 text-destructive",
        outline: "text-foreground",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export function Badge({
  className,
  variant,
  ...props
}: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

const STATUS: Record<string, VariantProps<typeof badgeVariants>["variant"]> = {
  ready: "success",
  completed: "success",
  approved: "success",
  succeeded: "success",
  ok: "success",
  pending: "secondary",
  queued: "secondary",
  processing: "warning",
  running: "warning",
  awaiting_approval: "warning",
  failed: "destructive",
  rejected: "destructive",
  error: "destructive",
  tripped: "destructive",
  cancelled: "outline",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge variant={STATUS[status] ?? "outline"}>{status.replaceAll("_", " ")}</Badge>;
}
