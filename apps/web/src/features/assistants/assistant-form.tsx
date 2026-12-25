"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox, Field, Input, NativeSelect, Textarea } from "@/components/ui/input";
import { useKnowledgeBases, useModels, useToolCatalog } from "@/lib/queries";
import type { Assistant, AssistantCreate } from "@/lib/types";

const optionalNumber = (min: number, max: number) =>
  z.preprocess(
    (v) => (v === "" || v === null || Number.isNaN(v) ? null : Number(v)),
    z.number().min(min).max(max).nullable(),
  );

export const assistantSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(200),
  description: z.string().max(2000),
  instructions: z.string().max(20000),
  mode: z.enum(["chat", "agent"]),
  model: z.string().min(1),
  temperature: optionalNumber(0, 2),
  knowledge_base_ids: z.array(z.string()),
  builtin_tools: z.array(z.string()),
  tool_ids: z.array(z.string()),
  memory_enabled: z.boolean(),
  visibility: z.enum(["workspace", "private"]),
  settings: z.object({
    retrieval_mode: z.enum(["hybrid", "semantic", "keyword"]),
    top_k: z.coerce.number<number>().int().min(1).max(30),
    rerank: z.boolean(),
    query_rewrite: z.boolean(),
    min_score: optionalNumber(-1, 1),
    history_messages: z.coerce.number<number>().int().min(0).max(100),
    max_turns: z.coerce.number<number>().int().min(1).max(25),
    timeout_seconds: z.coerce.number<number>().int().min(10).max(600),
    approval_required_tools: z.array(z.string()),
  }),
});
export type AssistantValues = z.input<typeof assistantSchema>;
type AssistantOutput = z.output<typeof assistantSchema>;

export function defaultsFrom(a: Assistant | undefined, defaultModel: string): AssistantValues {
  const s = (a?.settings ?? {}) as Partial<AssistantValues["settings"]>;
  return {
    name: a?.name ?? "",
    description: a?.description ?? "",
    instructions: a?.instructions ?? "",
    mode: a?.mode ?? "chat",
    model: a?.model ?? defaultModel,
    temperature: a?.temperature ?? null,
    knowledge_base_ids: a?.knowledge_base_ids ?? [],
    builtin_tools: a?.builtin_tools ?? ["knowledge_search"],
    tool_ids: a?.tool_ids ?? [],
    memory_enabled: a?.memory_enabled ?? false,
    visibility: a?.visibility ?? "workspace",
    settings: {
      retrieval_mode: s.retrieval_mode ?? "hybrid",
      top_k: s.top_k ?? 6,
      rerank: s.rerank ?? false,
      query_rewrite: s.query_rewrite ?? true,
      min_score: s.min_score ?? null,
      history_messages: s.history_messages ?? 12,
      max_turns: s.max_turns ?? 8,
      timeout_seconds: s.timeout_seconds ?? 120,
      approval_required_tools: s.approval_required_tools ?? [],
    },
  };
}

function toggle(list: string[], value: string, on: boolean) {
  return on ? Array.from(new Set([...list, value])) : list.filter((v) => v !== value);
}

export function AssistantForm({
  initial,
  submitLabel,
  pending,
  onSubmit,
}: {
  initial: AssistantValues;
  submitLabel: string;
  pending: boolean;
  onSubmit: (body: AssistantCreate) => void;
}) {
  const models = useModels();
  const kbs = useKnowledgeBases();
  const catalog = useToolCatalog();
  const form = useForm<AssistantValues, unknown, AssistantOutput>({
    resolver: zodResolver(assistantSchema),
    defaultValues: initial,
  });
  const {
    register,
    control,
    setValue,
    handleSubmit,
    formState: { errors },
  } = form;
  const mode = useWatch({ control, name: "mode" });
  const kbIds = useWatch({ control, name: "knowledge_base_ids" });
  const builtin = useWatch({ control, name: "builtin_tools" });
  const toolIds = useWatch({ control, name: "tool_ids" });
  const approval = useWatch({ control, name: "settings.approval_required_tools" });
  const builtinTools = catalog.data?.filter((t) => t.kind === "builtin") ?? [];
  const externalTools = catalog.data?.filter((t) => t.kind !== "builtin") ?? [];

  return (
    <form onSubmit={handleSubmit((v) => onSubmit(v as AssistantCreate))} className="grid gap-6" noValidate>
      <Card>
        <CardHeader>
          <CardTitle>Basics</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="a-name" error={errors.name?.message}>
              <Input id="a-name" aria-invalid={!!errors.name} {...register("name")} />
            </Field>
            <Field
              label="Mode"
              htmlFor="a-mode"
              hint={
                mode === "agent"
                  ? "Plans and calls tools; may pause for approval."
                  : "Answers from knowledge with citations."
              }
            >
              <NativeSelect id="a-mode" {...register("mode")}>
                <option value="chat">Chat (RAG)</option>
                <option value="agent">Agent (tools)</option>
              </NativeSelect>
            </Field>
          </div>
          <Field label="Description" htmlFor="a-desc">
            <Input id="a-desc" {...register("description")} />
          </Field>
          <Field
            label="Instructions"
            htmlFor="a-instr"
            hint="Role, tone and domain rules. Platform security policy always takes precedence."
            error={errors.instructions?.message}
          >
            <Textarea id="a-instr" rows={6} {...register("instructions")} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Model" htmlFor="a-model">
              <NativeSelect id="a-model" {...register("model")}>
                {(models.data?.allowed ?? [initial.model]).map((m) => (
                  <option key={m} value={m}>
                    {m}
                    {m === models.data?.default ? " (default)" : ""}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field
              label="Temperature"
              htmlFor="a-temp"
              hint="Blank = model default"
              error={errors.temperature?.message}
            >
              <Input id="a-temp" type="number" step="0.1" min="0" max="2" {...register("temperature")} />
            </Field>
            <Field label="Visibility" htmlFor="a-vis">
              <NativeSelect id="a-vis" {...register("visibility")}>
                <option value="workspace">Everyone in the workspace</option>
                <option value="private">Only me and admins</option>
              </NativeSelect>
            </Field>
          </div>
          <Checkbox
            id="a-mem"
            label="Long-term memory (remembers user preferences across conversations)"
            {...register("memory_enabled")}
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Knowledge</CardTitle>
          <CardDescription>
            Answers are grounded only in the selected knowledge bases, filtered by each user&apos;s access.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          <fieldset className="grid gap-2 sm:grid-cols-2">
            <legend className="sr-only">Knowledge bases</legend>
            {kbs.data?.length === 0 && (
              <p className="text-sm text-muted-foreground">No knowledge bases in this workspace.</p>
            )}
            {kbs.data?.map((kb) => (
              <Checkbox
                key={kb.id}
                id={`kb-${kb.id}`}
                label={`${kb.name} (${kb.document_count ?? 0} docs)`}
                checked={kbIds.includes(kb.id)}
                onChange={(e) =>
                  setValue("knowledge_base_ids", toggle(kbIds, kb.id, e.target.checked), {
                    shouldDirty: true,
                  })
                }
              />
            ))}
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-4">
            <Field label="Retrieval" htmlFor="s-mode">
              <NativeSelect id="s-mode" {...register("settings.retrieval_mode")}>
                <option value="hybrid">Hybrid</option>
                <option value="semantic">Semantic</option>
                <option value="keyword">Keyword</option>
              </NativeSelect>
            </Field>
            <Field label="Top K" htmlFor="s-topk" error={errors.settings?.top_k?.message}>
              <Input id="s-topk" type="number" {...register("settings.top_k")} />
            </Field>
            <Field
              label="Min similarity"
              htmlFor="s-min"
              hint="Optional, -1…1"
              error={errors.settings?.min_score?.message}
            >
              <Input id="s-min" type="number" step="0.05" {...register("settings.min_score")} />
            </Field>
            <Field
              label="History messages"
              htmlFor="s-hist"
              error={errors.settings?.history_messages?.message}
            >
              <Input id="s-hist" type="number" {...register("settings.history_messages")} />
            </Field>
          </div>
          <div className="flex flex-wrap gap-6">
            <Checkbox id="s-rerank" label="LLM reranking" {...register("settings.rerank")} />
            <Checkbox
              id="s-rewrite"
              label="Rewrite follow-up questions"
              {...register("settings.query_rewrite")}
            />
          </div>
        </CardContent>
      </Card>

      {mode === "agent" && (
        <Card>
          <CardHeader>
            <CardTitle>Agent tools & limits</CardTitle>
            <CardDescription>
              Only tools selected here are exposed to the agent. External tools must be enabled by an
              administrator in Integrations first.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-5">
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium">Built-in tools</legend>
              {builtinTools.map((t) => (
                <div
                  key={t.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2"
                >
                  <Checkbox
                    id={`bt-${t.id}`}
                    label={t.name}
                    checked={builtin.includes(t.name)}
                    onChange={(e) =>
                      setValue("builtin_tools", toggle(builtin, t.name, e.target.checked), {
                        shouldDirty: true,
                      })
                    }
                  />
                  <span className="flex-1 text-xs text-muted-foreground">{t.description}</span>
                  {t.requires_approval ? (
                    <span className="text-xs text-amber-600">always requires approval</span>
                  ) : (
                    <Checkbox
                      id={`ap-${t.id}`}
                      label="Require approval"
                      className="text-xs"
                      checked={approval.includes(t.name)}
                      onChange={(e) =>
                        setValue(
                          "settings.approval_required_tools",
                          toggle(approval, t.name, e.target.checked),
                          { shouldDirty: true },
                        )
                      }
                    />
                  )}
                </div>
              ))}
            </fieldset>
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium">External tools (MCP / HTTP)</legend>
              {externalTools.length === 0 && (
                <p className="text-sm text-muted-foreground">No external tools available.</p>
              )}
              {externalTools.map((t) => (
                <div
                  key={t.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2"
                >
                  <Checkbox
                    id={`et-${t.id}`}
                    label={`${t.name}${t.server ? ` · ${t.server}` : ""}`}
                    checked={toolIds.includes(t.id)}
                    disabled={t.enabled === false}
                    onChange={(e) =>
                      setValue("tool_ids", toggle(toolIds, t.id, e.target.checked), { shouldDirty: true })
                    }
                  />
                  <span className="flex-1 text-xs text-muted-foreground">{t.description}</span>
                  {t.enabled === false && (
                    <span className="text-xs text-muted-foreground">disabled by admin</span>
                  )}
                  {t.requires_approval && <span className="text-xs text-amber-600">requires approval</span>}
                </div>
              ))}
            </fieldset>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Max turns" htmlFor="s-turns" error={errors.settings?.max_turns?.message}>
                <Input id="s-turns" type="number" {...register("settings.max_turns")} />
              </Field>
              <Field
                label="Timeout (seconds)"
                htmlFor="s-timeout"
                error={errors.settings?.timeout_seconds?.message}
              >
                <Input id="s-timeout" type="number" {...register("settings.timeout_seconds")} />
              </Field>
            </div>
          </CardContent>
        </Card>
      )}
      <div>
        <Button type="submit" loading={pending}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
