"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FlaskConical, Play, Plus, Trash2, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Pager, useCursorPages } from "@/components/ui/pager";
import {
  EmptyState,
  ErrorState,
  PageHeader,
  PageSkeleton,
  Skeleton,
  StatCard,
} from "@/components/ui/feedback";
import { Checkbox, Field, Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAssistants, useKnowledgeBases, useOrgKey } from "@/lib/queries";
import type {
  EvalCase,
  EvalCaseIn,
  EvalDataset,
  EvalRun,
  EvalRunConfig,
  EvalRunDetail,
  Page,
} from "@/lib/types";
import { formatDate, formatRelative } from "@/lib/utils";

export const METRIC_LABELS: Record<string, string> = {
  hit_rate_at_k: "Hit rate @k",
  mrr: "MRR",
  citation_validity: "Citation validity",
  citation_correctness: "Citation correctness",
  faithfulness: "Faithfulness",
  answer_f1: "Answer F1",
  agent_success: "Agent success",
  pass_rate: "Pass rate",
};
const DEFAULT_THRESHOLDS = { hit_rate_at_k: 0.8, mrr: 0.6, citation_validity: 0.95 };

/** Parse a cases import: a JSON array, an object with `cases`, or JSONL. Throws with a readable message. */
export function parseCases(text: string): EvalCaseIn[] {
  const trimmed = text.trim();
  if (!trimmed) return [];
  let raw: unknown;
  try {
    raw = JSON.parse(trimmed);
  } catch {
    raw = trimmed
      .split(/\r?\n/)
      .filter((l) => l.trim())
      .map((l, i) => {
        try {
          return JSON.parse(l);
        } catch {
          throw new Error(`Line ${i + 1} is not valid JSON`);
        }
      });
  }
  const list = Array.isArray(raw) ? raw : (raw as { cases?: unknown }).cases;
  if (!Array.isArray(list))
    throw new Error("Expected a JSON array of cases or an object with a `cases` array");
  return list.map((c, i) => {
    const o = c as Record<string, unknown>;
    if (typeof o.question !== "string" || !o.question.trim())
      throw new Error(`Case ${i + 1} is missing a question`);
    const strs = (v: unknown, name: string) => {
      if (v === undefined || v === null) return [];
      if (!Array.isArray(v) || v.some((x) => typeof x !== "string"))
        throw new Error(`Case ${i + 1}: ${name} must be a list of strings`);
      return v as string[];
    };
    return {
      question: o.question,
      expected_answer: typeof o.expected_answer === "string" ? o.expected_answer : null,
      expected_sources: strs(o.expected_sources, "expected_sources"),
      expected_tools: strs(o.expected_tools, "expected_tools"),
    };
  });
}

export function describeConfig(c: Record<string, unknown>): string {
  const parts = [`${String(c.mode ?? "hybrid")} retrieval`, `top ${String(c.top_k ?? 5)}`];
  if (c.rerank) parts.push("rerank");
  if (c.query_rewrite) parts.push("query rewrite");
  if (c.generate_answers === false) parts.push("retrieval only");
  else if (c.judge) parts.push("LLM judge");
  if (c.assistant_id) parts.push("via assistant");
  return parts.join(" · ");
}

const fmtMetric = (v: unknown) => (typeof v === "number" ? v.toFixed(3) : "—");

function useDatasets() {
  const org = useOrgKey();
  return useQuery({ queryKey: [org, "eval-datasets"], queryFn: () => api<EvalDataset[]>("/evals/datasets") });
}
function useRuns(datasetId?: string, cursor?: string | null, limit = 20) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "eval-runs", datasetId ?? "all", cursor ?? null, limit],
    queryFn: () =>
      api<Page<EvalRun>>("/evals/runs", {
        query: { dataset_id: datasetId, cursor: cursor ?? undefined, limit },
      }),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.items.some((r) => r.status === "queued" || r.status === "running") ? 2000 : false,
  });
}

function CasesImport({
  value,
  onChange,
  error,
}: {
  value: string;
  onChange: (v: string) => void;
  error?: string;
}) {
  return (
    <Field
      label="Cases (JSON array, JSONL, or a dataset file)"
      htmlFor="cases-json"
      error={error}
      hint='Each case: {"question", "expected_answer"?, "expected_sources"?: [document titles], "expected_tools"?: [tool names]}'
    >
      <Textarea
        id="cases-json"
        rows={8}
        className="font-mono text-xs"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <input
        type="file"
        accept=".json,.jsonl,application/json"
        aria-label="Load cases from file"
        className="mt-1 text-xs"
        onChange={async (e) => {
          const f = e.target.files?.[0];
          if (f) onChange(await f.text());
        }}
      />
    </Field>
  );
}

function NewDatasetDialog() {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [kbIds, setKbIds] = useState<string[]>([]);
  const [casesText, setCasesText] = useState("");
  const [err, setErr] = useState<string>();
  const kbs = useKnowledgeBases();
  const org = useOrgKey();
  const qc = useQueryClient();
  const router = useRouter();
  const create = useMutation({
    mutationFn: (cases: EvalCaseIn[]) =>
      api<EvalDataset>("/evals/datasets", {
        method: "POST",
        body: { name, description, knowledge_base_ids: kbIds, cases },
      }),
    onSuccess: (ds) => {
      void qc.invalidateQueries({ queryKey: [org, "eval-datasets"] });
      setOpen(false);
      router.push(`/evaluations/${ds.id}`);
    },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <Plus /> New dataset
        </Button>
      </DialogTrigger>
      <DialogContent
        title="New evaluation dataset"
        description="Questions with expected sources and answers, evaluated against one or more knowledge bases."
      >
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (kbIds.length === 0) return setErr("Select at least one knowledge base");
            try {
              setErr(undefined);
              create.mutate(parseCases(casesText));
            } catch (x) {
              setErr((x as Error).message);
            }
          }}
        >
          <Field label="Name" htmlFor="ds-name">
            <Input
              id="ds-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={200}
            />
          </Field>
          <Field label="Description" htmlFor="ds-desc">
            <Input
              id="ds-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={2000}
            />
          </Field>
          <fieldset className="grid gap-1">
            <legend className="mb-1 text-sm font-medium">Knowledge bases</legend>
            {kbs.data?.length === 0 && (
              <p className="text-sm text-muted-foreground">No knowledge bases in this workspace.</p>
            )}
            {kbs.data?.map((kb) => (
              <Checkbox
                key={kb.id}
                id={`ds-kb-${kb.id}`}
                label={kb.name}
                checked={kbIds.includes(kb.id)}
                onChange={(e) =>
                  setKbIds((ids) => (e.target.checked ? [...ids, kb.id] : ids.filter((i) => i !== kb.id)))
                }
              />
            ))}
          </fieldset>
          <CasesImport value={casesText} onChange={setCasesText} error={err} />
          <Button type="submit" loading={create.isPending}>
            Create dataset
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function RunsTable({ runs, datasets }: { runs: EvalRun[]; datasets?: EvalDataset[] }) {
  const names = new Map(datasets?.map((d) => [d.id, d.name]));
  return (
    <Table>
      <THead>
        <tr>
          <TH>Run</TH>
          {datasets && <TH>Dataset</TH>}
          <TH>Status</TH>
          <TH className="text-right">Hit rate</TH>
          <TH className="text-right">MRR</TH>
          <TH className="text-right">Citations</TH>
          <TH>Gate</TH>
        </tr>
      </THead>
      <TBody>
        {runs.map((r) => {
          const m = r.metrics as Record<string, unknown>;
          return (
            <TR key={r.id}>
              <TD>
                <Link href={`/evaluations/runs/${r.id}`} className="font-medium hover:underline">
                  {formatDate(r.created_at)}
                </Link>
                <p className="text-xs text-muted-foreground">
                  {String((r.config as Record<string, unknown>).mode ?? "hybrid")} · k=
                  {String((r.config as Record<string, unknown>).top_k ?? 5)}
                </p>
              </TD>
              {datasets && <TD>{names.get(r.dataset_id) ?? "—"}</TD>}
              <TD>
                <StatusBadge status={r.status} />
              </TD>
              <TD className="text-right tabular-nums">{fmtMetric(m.hit_rate_at_k)}</TD>
              <TD className="text-right tabular-nums">{fmtMetric(m.mrr)}</TD>
              <TD className="text-right tabular-nums">{fmtMetric(m.citation_validity)}</TD>
              <TD>{r.status === "completed" && <GateBadge passed={m.passed === true} />}</TD>
            </TR>
          );
        })}
      </TBody>
    </Table>
  );
}

function GateBadge({ passed }: { passed: boolean }) {
  return passed ? (
    <span className="inline-flex items-center gap-1 text-xs text-emerald-700 dark:text-emerald-400">
      <CheckCircle2 className="size-3.5" /> passed
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-xs text-destructive">
      <XCircle className="size-3.5" /> failed
    </span>
  );
}

export function EvaluationsView() {
  const datasets = useDatasets();
  const runs = useRuns();
  const { can } = useAuth();
  return (
    <>
      <PageHeader
        title="Evaluations"
        description="Measure retrieval quality, citation accuracy and agent success, and gate regressions."
        actions={can("evals:manage") && <NewDatasetDialog />}
      />
      {datasets.isError && <ErrorState error={datasets.error} />}
      {datasets.isLoading && <Skeleton className="h-32" />}
      {datasets.data?.length === 0 && (
        <EmptyState
          icon={<FlaskConical className="size-8" />}
          title="No datasets yet"
          description="Create a dataset of questions with expected sources to start measuring quality."
        />
      )}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {datasets.data?.map((d) => (
          <Link
            key={d.id}
            href={`/evaluations/${d.id}`}
            className="rounded-lg border bg-card p-4 transition-colors hover:bg-accent"
          >
            <p className="font-medium">{d.name}</p>
            <p className="line-clamp-2 text-sm text-muted-foreground">{d.description || "No description"}</p>
            <p className="mt-2 text-xs text-muted-foreground">
              {d.case_count} cases · {d.knowledge_base_ids.length} knowledge bases ·{" "}
              {formatRelative(d.created_at)}
            </p>
          </Link>
        ))}
      </div>
      {!!runs.data?.items.length && (
        <Card className="mt-6">
          <CardHeader>
            <CardTitle>Recent runs</CardTitle>
          </CardHeader>
          <CardContent>
            <RunsTable runs={runs.data.items} datasets={datasets.data} />
          </CardContent>
        </Card>
      )}
    </>
  );
}

function StartRunDialog({ dataset }: { dataset: EvalDataset }) {
  const [open, setOpen] = useState(false);
  const assistants = useAssistants();
  const [cfg, setCfg] = useState<EvalRunConfig>({
    assistant_id: null,
    mode: "hybrid",
    top_k: 5,
    rerank: false,
    query_rewrite: false,
    generate_answers: true,
    judge: true,
    thresholds: { ...DEFAULT_THRESHOLDS },
  });
  const org = useOrgKey();
  const qc = useQueryClient();
  const router = useRouter();
  const start = useMutation({
    mutationFn: () => api<EvalRun>(`/evals/datasets/${dataset.id}/runs`, { method: "POST", body: cfg }),
    onSuccess: (run) => {
      void qc.invalidateQueries({ queryKey: [org, "eval-runs"] });
      setOpen(false);
      toast.success("Evaluation queued");
      router.push(`/evaluations/runs/${run.id}`);
    },
  });
  const selected = assistants.data?.find((a) => a.id === cfg.assistant_id);
  const thresholds = cfg.thresholds ?? {};
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button disabled={dataset.case_count === 0}>
          <Play /> Run evaluation
        </Button>
      </DialogTrigger>
      <DialogContent
        title="Run evaluation"
        description={`${dataset.case_count} cases from “${dataset.name}”.`}
      >
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            start.mutate();
          }}
        >
          <Field
            label="Assistant (optional)"
            htmlFor="run-assistant"
            hint="Agent-mode assistants are scored on agent success and expected tools."
          >
            <NativeSelect
              id="run-assistant"
              value={cfg.assistant_id ?? ""}
              onChange={(e) => setCfg({ ...cfg, assistant_id: e.target.value || null })}
            >
              <option value="">None: plain retrieval over the dataset&apos;s knowledge bases</option>
              {assistants.data?.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.mode})
                </option>
              ))}
            </NativeSelect>
          </Field>
          {selected?.mode !== "agent" && (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Retrieval mode" htmlFor="run-mode">
                  <NativeSelect
                    id="run-mode"
                    value={cfg.mode}
                    onChange={(e) => setCfg({ ...cfg, mode: e.target.value as EvalRunConfig["mode"] })}
                  >
                    <option value="hybrid">Hybrid</option>
                    <option value="semantic">Semantic</option>
                    <option value="keyword">Keyword</option>
                  </NativeSelect>
                </Field>
                <Field label="Top k" htmlFor="run-k">
                  <Input
                    id="run-k"
                    type="number"
                    min={1}
                    max={50}
                    value={cfg.top_k}
                    onChange={(e) => setCfg({ ...cfg, top_k: Number(e.target.value) })}
                  />
                </Field>
              </div>
              <div className="flex flex-wrap gap-4">
                <Checkbox
                  id="run-rerank"
                  label="Rerank"
                  checked={!!cfg.rerank}
                  onChange={(e) => setCfg({ ...cfg, rerank: e.target.checked })}
                />
                <Checkbox
                  id="run-rewrite"
                  label="Query rewrite"
                  checked={!!cfg.query_rewrite}
                  onChange={(e) => setCfg({ ...cfg, query_rewrite: e.target.checked })}
                />
                <Checkbox
                  id="run-answers"
                  label="Generate answers"
                  checked={!!cfg.generate_answers}
                  onChange={(e) =>
                    setCfg({
                      ...cfg,
                      generate_answers: e.target.checked,
                      judge: e.target.checked && !!cfg.judge,
                    })
                  }
                />
                <Checkbox
                  id="run-judge"
                  label="LLM judge"
                  disabled={!cfg.generate_answers}
                  checked={!!cfg.judge}
                  onChange={(e) => setCfg({ ...cfg, judge: e.target.checked })}
                />
              </div>
            </>
          )}
          <fieldset className="grid gap-2 sm:grid-cols-3">
            <legend className="mb-1 text-sm font-medium">Pass thresholds</legend>
            {Object.keys(DEFAULT_THRESHOLDS).map((k) => (
              <Field key={k} label={METRIC_LABELS[k]} htmlFor={`th-${k}`}>
                <Input
                  id={`th-${k}`}
                  type="number"
                  step="0.01"
                  min={0}
                  max={1}
                  value={thresholds[k] ?? ""}
                  onChange={(e) =>
                    setCfg({ ...cfg, thresholds: { ...thresholds, [k]: Number(e.target.value) } })
                  }
                />
              </Field>
            ))}
          </fieldset>
          <Button type="submit" loading={start.isPending}>
            Start run
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AddCasesDialog({ datasetId }: { datasetId: string }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string>();
  const org = useOrgKey();
  const qc = useQueryClient();
  const add = useMutation({
    mutationFn: (cases: EvalCaseIn[]) =>
      api(`/evals/datasets/${datasetId}/cases`, { method: "POST", body: cases }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [org, "eval-cases", datasetId] });
      void qc.invalidateQueries({ queryKey: [org, "eval-dataset", datasetId] });
      setOpen(false);
      setText("");
    },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <Plus /> Add cases
        </Button>
      </DialogTrigger>
      <DialogContent title="Add cases">
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            try {
              const cases = parseCases(text);
              if (!cases.length) return setErr("No cases found");
              setErr(undefined);
              add.mutate(cases);
            } catch (x) {
              setErr((x as Error).message);
            }
          }}
        >
          <CasesImport value={text} onChange={setText} error={err} />
          <Button type="submit" loading={add.isPending}>
            Add cases
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function DatasetView() {
  const { datasetId } = useParams<{ datasetId: string }>();
  const org = useOrgKey();
  const qc = useQueryClient();
  const router = useRouter();
  const { can } = useAuth();
  const ds = useQuery({
    queryKey: [org, "eval-dataset", datasetId],
    queryFn: () => api<EvalDataset>(`/evals/datasets/${datasetId}`),
  });
  const cases = useQuery({
    queryKey: [org, "eval-cases", datasetId],
    queryFn: () => api<EvalCase[]>(`/evals/datasets/${datasetId}/cases`),
  });
  const runPages = useCursorPages();
  const runs = useRuns(datasetId, runPages.cursor);
  // "Compare latest two" always uses the newest runs, whatever page is shown.
  const latest = useRuns(datasetId, null);
  const delCase = useMutation({
    mutationFn: (id: string) => api(`/evals/datasets/${datasetId}/cases/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [org, "eval-cases", datasetId] });
      void qc.invalidateQueries({ queryKey: [org, "eval-dataset", datasetId] });
    },
  });
  const delDs = useMutation({
    mutationFn: () => api(`/evals/datasets/${datasetId}`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [org, "eval-datasets"] });
      router.push("/evaluations");
    },
  });
  if (ds.isError) return <ErrorState error={ds.error} />;
  if (!ds.data) return <PageSkeleton />;
  const manage = can("evals:manage");
  const completed = latest.data?.items.filter((r) => r.status === "completed") ?? [];
  return (
    <>
      <PageHeader
        title={ds.data.name}
        description={ds.data.description || `${ds.data.case_count} cases`}
        back={{ href: "/evaluations", label: "Evaluations" }}
        actions={
          manage && (
            <>
              <Button
                variant="ghost"
                aria-label="Delete dataset"
                onClick={() => window.confirm("Delete this dataset and all its runs?") && delDs.mutate()}
              >
                <Trash2 />
              </Button>
              <AddCasesDialog datasetId={datasetId} />
              <StartRunDialog dataset={ds.data} />
            </>
          )
        }
      />
      <div className="grid gap-4">
        <Card>
          <CardHeader className="flex-row items-center justify-between gap-2">
            <CardTitle>Runs</CardTitle>
            {completed.length >= 2 && (
              <Button asChild size="sm" variant="outline">
                <Link href={`/evaluations/compare?base=${completed[1].id}&run=${completed[0].id}`}>
                  Compare latest two
                </Link>
              </Button>
            )}
          </CardHeader>
          <CardContent>
            {runs.data?.items.length ? (
              <div className="grid gap-3">
                <RunsTable runs={runs.data.items} />
                <Pager pages={runPages} nextCursor={runs.data.next_cursor} />
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">No runs yet.</p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Cases ({cases.data?.length ?? "…"})</CardTitle>
          </CardHeader>
          <CardContent>
            {cases.isLoading && <Skeleton className="h-24" />}
            {cases.data && (
              <Table>
                <THead>
                  <tr>
                    <TH>Question</TH>
                    <TH>Expected sources</TH>
                    <TH>Expected answer</TH>
                    <TH />
                  </tr>
                </THead>
                <TBody>
                  {cases.data.map((c) => (
                    <TR key={c.id}>
                      <TD className="max-w-sm">{c.question}</TD>
                      <TD className="text-xs">
                        {[
                          ...(c.expected_sources ?? []),
                          ...(c.expected_tools ?? []).map((t) => `tool:${t}`),
                        ].join(", ") || "—"}
                      </TD>
                      <TD className="max-w-xs text-xs text-muted-foreground">{c.expected_answer ?? "—"}</TD>
                      <TD className="text-right">
                        {manage && (
                          <Button
                            size="icon"
                            variant="ghost"
                            aria-label="Delete case"
                            onClick={() => delCase.mutate(c.id)}
                          >
                            <Trash2 />
                          </Button>
                        )}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  );
}

export function RunView() {
  const { runId } = useParams<{ runId: string }>();
  const org = useOrgKey();
  const run = useQuery({
    queryKey: [org, "eval-run", runId],
    queryFn: () => api<EvalRunDetail>(`/evals/runs/${runId}`),
    refetchInterval: (q) =>
      q.state.data && ["queued", "running"].includes(q.state.data.status) ? 2000 : false,
  });
  const cases = useQuery({
    queryKey: [org, "eval-cases", run.data?.dataset_id],
    queryFn: () => api<EvalCase[]>(`/evals/datasets/${run.data!.dataset_id}/cases`),
    enabled: !!run.data,
  });
  const [onlyFailed, setOnlyFailed] = useState(false);
  if (run.isError) return <ErrorState error={run.error} />;
  if (!run.data) return <PageSkeleton />;
  const r = run.data;
  const m = r.metrics as Record<string, unknown>;
  const questions = new Map(cases.data?.map((c) => [c.id, c]));
  const failures = (m.threshold_failures as string[] | undefined) ?? [];
  const results = onlyFailed ? r.results.filter((x) => !x.passed) : r.results;
  return (
    <>
      <PageHeader
        title={`Evaluation run · ${formatDate(r.created_at)}`}
        description={describeConfig(r.config as Record<string, unknown>)}
        back={{ href: `/evaluations/${r.dataset_id}`, label: "Dataset" }}
        actions={<StatusBadge status={r.status} />}
      />
      {r.status === "failed" && <ErrorState error={new Error(r.error ?? "Run failed")} />}
      {(r.status === "queued" || r.status === "running") && (
        <p className="mb-4 text-sm text-muted-foreground">Running… results appear when all cases finish.</p>
      )}
      {r.status === "completed" && (
        <>
          <div className="mb-2 flex items-center gap-3">
            <GateBadge passed={m.passed === true} />
            {failures.length > 0 && (
              <p className="text-sm text-destructive">Below threshold: {failures.join(", ")}</p>
            )}
          </div>
          <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Object.keys(METRIC_LABELS)
              .filter((k) => typeof m[k] === "number")
              .map((k) => (
                <StatCard key={k} label={METRIC_LABELS[k]} value={fmtMetric(m[k])} />
              ))}
          </div>
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <div>
                <CardTitle>Per-case results</CardTitle>
                <CardDescription>
                  {r.results.filter((x) => x.passed).length} of {r.results.length} passed
                </CardDescription>
              </div>
              <Checkbox
                id="only-failed"
                label="Only failures"
                checked={onlyFailed}
                onChange={(e) => setOnlyFailed(e.target.checked)}
              />
            </CardHeader>
            <CardContent>
              <Table>
                <THead>
                  <tr>
                    <TH>Case</TH>
                    <TH>Retrieved</TH>
                    <TH>Scores</TH>
                    <TH>Result</TH>
                  </tr>
                </THead>
                <TBody>
                  {results.map((x) => {
                    const c = questions.get(x.case_id);
                    return (
                      <TR key={x.id}>
                        <TD className="max-w-xs align-top">
                          <p>{c?.question ?? x.case_id}</p>
                          {c?.expected_sources?.length ? (
                            <p className="text-xs text-muted-foreground">
                              expects {c.expected_sources.join(", ")}
                            </p>
                          ) : null}
                          {x.answer && (
                            <details className="mt-1 text-xs">
                              <summary className="cursor-pointer text-muted-foreground">Answer</summary>
                              <p className="mt-1 whitespace-pre-wrap">{x.answer}</p>
                            </details>
                          )}
                        </TD>
                        <TD className="align-top text-xs">
                          <ol className="list-decimal pl-4">
                            {(x.retrieved as Record<string, unknown>[]).slice(0, 5).map((d, i) => (
                              <li key={i}>
                                {String(
                                  d.document_title ??
                                    (d.tools as string[] | undefined)?.join(", ") ??
                                    d.status ??
                                    "",
                                )}
                              </li>
                            ))}
                          </ol>
                        </TD>
                        <TD className="align-top text-xs tabular-nums">
                          {Object.entries(x.metrics).map(([k, v]) => (
                            <p key={k}>
                              {k}: {fmtMetric(v)}
                            </p>
                          ))}
                        </TD>
                        <TD className="align-top">
                          {x.passed ? <GateBadge passed /> : <GateBadge passed={false} />}
                        </TD>
                      </TR>
                    );
                  })}
                </TBody>
              </Table>
            </CardContent>
          </Card>
        </>
      )}
    </>
  );
}

type Comparison = {
  base_run_id: string;
  run_id: string;
  deltas: Record<string, number>;
  regressions: string[];
};

export function CompareView() {
  const sp = useSearchParams();
  const base = sp.get("base");
  const runId = sp.get("run");
  const org = useOrgKey();
  const q = useQuery({
    queryKey: [org, "eval-compare", base, runId],
    queryFn: () => api<Comparison>("/evals/runs/compare", { query: { base, run: runId } }),
    enabled: !!base && !!runId,
  });
  if (!base || !runId) return <ErrorState error={new Error("Choose two runs to compare")} />;
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <PageSkeleton />;
  return (
    <>
      <PageHeader
        title="Compare runs"
        description="Change in each metric from the base run to the candidate run."
        back={{ href: "/evaluations", label: "Evaluations" }}
      />
      <p className="mb-3 text-sm">
        <Link className="underline" href={`/evaluations/runs/${base}`}>
          Base run
        </Link>{" "}
        →{" "}
        <Link className="underline" href={`/evaluations/runs/${runId}`}>
          Candidate run
        </Link>
      </p>
      {q.data.regressions.length > 0 ? (
        <p className="mb-3 flex items-center gap-1 text-sm text-destructive">
          <XCircle className="size-4" /> Regressions:{" "}
          {q.data.regressions.map((k) => METRIC_LABELS[k] ?? k).join(", ")}
        </p>
      ) : (
        <p className="mb-3 flex items-center gap-1 text-sm text-emerald-700 dark:text-emerald-400">
          <CheckCircle2 className="size-4" /> No regressions
        </p>
      )}
      <Table>
        <THead>
          <tr>
            <TH>Metric</TH>
            <TH className="text-right">Δ</TH>
          </tr>
        </THead>
        <TBody>
          {Object.entries(q.data.deltas).map(([k, v]) => (
            <TR key={k}>
              <TD>{METRIC_LABELS[k] ?? k}</TD>
              <TD
                className={`text-right tabular-nums ${q.data.regressions.includes(k) ? "text-destructive" : ""}`}
              >
                {v > 0 ? "+" : ""}
                {v.toFixed(3)}
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </>
  );
}
