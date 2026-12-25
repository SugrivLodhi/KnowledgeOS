"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState, ErrorState, PageHeader, Skeleton } from "@/components/ui/feedback";
import { Field, Input, NativeSelect, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useCurrentWorkspace } from "@/lib/auth";
import { useKnowledgeBases, useOrgKey } from "@/lib/queries";
import type { KnowledgeBase } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

export const kbSchema = z
  .object({
    name: z.string().trim().min(1, "Name is required").max(200),
    description: z.string().max(4000),
    strategy: z.enum(["heading", "recursive"]),
    chunk_size: z.coerce.number<number>().int().min(100).max(4000),
    chunk_overlap: z.coerce.number<number>().int().min(0).max(1000),
  })
  .refine((v) => v.chunk_overlap < v.chunk_size, {
    message: "Overlap must be smaller than the chunk size",
    path: ["chunk_overlap"],
  });
export type KbValues = z.infer<typeof kbSchema>;

export function KbFormFields({ form }: { form: ReturnType<typeof useForm<KbValues>> }) {
  const {
    register,
    formState: { errors },
  } = form;
  return (
    <>
      <Field label="Name" htmlFor="kb-name" error={errors.name?.message}>
        <Input id="kb-name" aria-invalid={!!errors.name} {...register("name")} />
      </Field>
      <Field label="Description" htmlFor="kb-desc" error={errors.description?.message}>
        <Textarea id="kb-desc" rows={2} {...register("description")} />
      </Field>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Chunking" htmlFor="kb-strategy">
          <NativeSelect id="kb-strategy" {...register("strategy")}>
            <option value="heading">Heading-aware</option>
            <option value="recursive">Recursive</option>
          </NativeSelect>
        </Field>
        <Field label="Chunk size (tokens)" htmlFor="kb-size" error={errors.chunk_size?.message}>
          <Input id="kb-size" type="number" {...register("chunk_size")} />
        </Field>
        <Field label="Overlap" htmlFor="kb-overlap" error={errors.chunk_overlap?.message}>
          <Input id="kb-overlap" type="number" {...register("chunk_overlap")} />
        </Field>
      </div>
    </>
  );
}

function CreateKbDialog() {
  const [open, setOpen] = useState(false);
  const { workspace } = useCurrentWorkspace();
  const org = useOrgKey();
  const qc = useQueryClient();
  const router = useRouter();
  const form = useForm<KbValues>({
    resolver: zodResolver(kbSchema),
    defaultValues: { name: "", description: "", strategy: "heading", chunk_size: 700, chunk_overlap: 100 },
  });
  const create = useMutation({
    mutationFn: (v: KbValues) =>
      api<KnowledgeBase>(`/workspaces/${workspace!.id}/knowledge-bases`, {
        method: "POST",
        body: {
          name: v.name,
          description: v.description,
          chunking_config: { strategy: v.strategy, chunk_size: v.chunk_size, chunk_overlap: v.chunk_overlap },
        },
      }),
    onSuccess: (kb) => {
      void qc.invalidateQueries({ queryKey: [org, "kbs"] });
      setOpen(false);
      form.reset();
      router.push(`/knowledge/${kb.id}`);
    },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button disabled={!workspace}>
          <Plus /> New knowledge base
        </Button>
      </DialogTrigger>
      <DialogContent title="New knowledge base" description={`In workspace ${workspace?.name ?? ""}`}>
        <form onSubmit={form.handleSubmit((v) => create.mutate(v))} className="grid gap-4" noValidate>
          <KbFormFields form={form} />
          <Button type="submit" loading={create.isPending}>
            Create
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function KnowledgeListView() {
  const { workspace } = useCurrentWorkspace();
  const kbs = useKnowledgeBases();
  return (
    <>
      <PageHeader
        title="Knowledge"
        description={`Knowledge bases in ${workspace?.name ?? "this workspace"}. Documents are parsed, chunked and indexed for hybrid search.`}
        actions={<CreateKbDialog />}
      />
      {kbs.isError && <ErrorState error={kbs.error} retry={() => kbs.refetch()} />}
      {kbs.isLoading && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
        </div>
      )}
      {kbs.data?.length === 0 && (
        <EmptyState
          icon={<BookOpen className="size-8" />}
          title="No knowledge bases"
          description="Create a knowledge base, then upload PDFs, Word documents, Markdown, HTML, CSV or JSON."
        />
      )}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {kbs.data?.map((kb) => (
          <Link key={kb.id} href={`/knowledge/${kb.id}`} className="group">
            <Card className="h-full transition-colors group-hover:border-primary/50">
              <CardHeader>
                <CardTitle>{kb.name}</CardTitle>
                <CardDescription className="line-clamp-2">
                  {kb.description || "No description"}
                </CardDescription>
                <p className="pt-2 text-xs text-muted-foreground">
                  {kb.document_count ?? 0} documents · updated {formatRelative(kb.updated_at)}
                </p>
              </CardHeader>
            </Card>
          </Link>
        ))}
      </div>
    </>
  );
}
