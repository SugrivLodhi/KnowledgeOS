"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plug, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState, ErrorState, PageHeader, Skeleton } from "@/components/ui/feedback";
import { Checkbox, Field, Input, NativeSelect, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useMcpServers, useOrgKey, useTools } from "@/lib/queries";
import type { McpServer, Tool } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

function AddServerDialog() {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", url: "", auth_header_name: "Authorization", auth_secret: "" });
  const org = useOrgKey();
  const qc = useQueryClient();
  const add = useMutation({
    mutationFn: () =>
      api<McpServer>("/mcp-servers", {
        method: "POST",
        body: {
          ...form,
          auth_header_name: form.auth_secret ? form.auth_header_name : null,
          auth_secret: form.auth_secret || null,
        },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [org, "mcp-servers"] });
      setOpen(false);
      setForm({ name: "", url: "", auth_header_name: "Authorization", auth_secret: "" });
      toast.success("Server registered. Run discovery to list its tools.");
    },
  });
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [k]: e.target.value });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <Plus /> Add MCP server
        </Button>
      </DialogTrigger>
      <DialogContent
        title="Add MCP server"
        description="Streamable HTTP endpoint. Private network addresses are blocked unless allow-listed."
      >
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <Field label="Name" htmlFor="mcp-name">
            <Input id="mcp-name" value={form.name} onChange={set("name")} required maxLength={100} />
          </Field>
          <Field label="URL" htmlFor="mcp-url">
            <Input
              id="mcp-url"
              type="url"
              placeholder="https://tools.example.com/mcp"
              value={form.url}
              onChange={set("url")}
              required
            />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Auth header" htmlFor="mcp-header">
              <Input id="mcp-header" value={form.auth_header_name} onChange={set("auth_header_name")} />
            </Field>
            <Field label="Secret" htmlFor="mcp-secret" hint="Encrypted at rest; never shown again.">
              <Input
                id="mcp-secret"
                type="password"
                autoComplete="off"
                placeholder="Bearer …"
                value={form.auth_secret}
                onChange={set("auth_secret")}
              />
            </Field>
          </div>
          <Button type="submit" loading={add.isPending}>
            Register server
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ToolRow({ tool }: { tool: Tool }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const update = useMutation({
    mutationFn: (body: Partial<Pick<Tool, "enabled" | "requires_approval">>) =>
      api<Tool>(`/tools/${tool.id}`, { method: "PATCH", body }),
    onSuccess: (saved) => {
      qc.setQueryData<Tool[]>([org, "tools"], (old) => old?.map((t) => (t.id === saved.id ? saved : t)));
      void qc.invalidateQueries({ queryKey: [org, "tools"] });
      void qc.invalidateQueries({ queryKey: [org, "tool-catalog"] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/tools/${tool.id}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [org, "tools"] }),
  });
  // Optimistic: while a toggle is saving, show the requested value instead of snapping back.
  const pending = update.isPending ? update.variables : undefined;
  const enabled = pending?.enabled ?? tool.enabled;
  const requiresApproval = pending?.requires_approval ?? tool.requires_approval;
  const forcedApproval = tool.kind === "http" && (tool.config as { method?: string }).method !== "GET";
  return (
    <TR>
      <TD>
        <p className="font-mono text-sm font-medium">{tool.name}</p>
        <p className="max-w-md text-xs text-muted-foreground">{tool.description}</p>
      </TD>
      <TD>
        <Checkbox
          id={`en-${tool.id}`}
          label={enabled ? "Enabled" : "Disabled"}
          checked={enabled}
          disabled={update.isPending}
          onChange={(e) => update.mutate({ enabled: e.target.checked })}
        />
      </TD>
      <TD>
        <Checkbox
          id={`ap-${tool.id}`}
          label="Requires approval"
          checked={requiresApproval}
          disabled={update.isPending || forcedApproval}
          title={forcedApproval ? "Non-GET HTTP tools always require approval" : undefined}
          onChange={(e) => update.mutate({ requires_approval: e.target.checked })}
        />
      </TD>
      <TD className="text-right">
        {tool.kind === "http" && (
          <Button
            size="icon"
            variant="ghost"
            aria-label={`Delete ${tool.name}`}
            onClick={() => window.confirm(`Delete ${tool.name}?`) && remove.mutate()}
          >
            <Trash2 />
          </Button>
        )}
      </TD>
    </TR>
  );
}

function ServerCard({ server, tools }: { server: McpServer; tools: Tool[] }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const discover = useMutation({
    mutationFn: () => api<Tool[]>(`/mcp-servers/${server.id}/discover`, { method: "POST" }),
    meta: { silent: true },
    onSuccess: (t) =>
      toast.success(`Discovered ${t.length} tools. New tools stay disabled until you enable them.`),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Discovery failed"),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: [org, "mcp-servers"] });
      void qc.invalidateQueries({ queryKey: [org, "tools"] });
    },
  });
  const toggle = useMutation({
    mutationFn: () =>
      api(`/mcp-servers/${server.id}`, { method: "PATCH", body: { enabled: !server.enabled } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [org, "mcp-servers"] }),
  });
  const remove = useMutation({
    mutationFn: () => api(`/mcp-servers/${server.id}`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [org, "mcp-servers"] });
      void qc.invalidateQueries({ queryKey: [org, "tools"] });
    },
  });
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
        <div className="grid gap-1">
          <CardTitle className="flex items-center gap-2">
            {server.name}{" "}
            <Badge variant={server.enabled ? "success" : "outline"}>
              {server.enabled ? "enabled" : "disabled"}
            </Badge>
          </CardTitle>
          <CardDescription className="break-all font-mono text-xs">{server.url}</CardDescription>
          <p className="text-xs text-muted-foreground">
            {server.has_auth_secret ? "Authenticated" : "No credentials"} · last discovery{" "}
            {formatRelative(server.last_discovered_at)}
          </p>
          {server.last_error && <p className="text-xs text-destructive">Last error: {server.last_error}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => discover.mutate()} loading={discover.isPending}>
            <RefreshCw /> Discover tools
          </Button>
          <Button size="sm" variant="outline" onClick={() => toggle.mutate()} loading={toggle.isPending}>
            {server.enabled ? "Disable" : "Enable"}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Delete ${server.name}`}
            onClick={() => window.confirm(`Delete ${server.name} and its tools?`) && remove.mutate()}
          >
            <Trash2 />
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {tools.length === 0 ? (
          <p className="text-sm text-muted-foreground">No tools discovered yet.</p>
        ) : (
          <Table>
            <THead>
              <tr>
                <TH>Tool</TH>
                <TH>Exposure</TH>
                <TH>Approval</TH>
                <TH />
              </tr>
            </THead>
            <TBody>
              {tools.map((t) => (
                <ToolRow key={t.id} tool={t} />
              ))}
            </TBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

const DEFAULT_SCHEMA = JSON.stringify(
  {
    type: "object",
    properties: { query: { type: "string", description: "Search text" } },
    required: ["query"],
  },
  null,
  2,
);

function HttpToolDialog() {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [method, setMethod] = useState<"GET" | "POST">("GET");
  const [url, setUrl] = useState("");
  const [schema, setSchema] = useState(DEFAULT_SCHEMA);
  const [schemaError, setSchemaError] = useState<string | null>(null);
  const org = useOrgKey();
  const qc = useQueryClient();
  const create = useMutation({
    mutationFn: (input_schema: unknown) =>
      api("/tools/http", {
        method: "POST",
        body: { name, description, input_schema, config: { method, url } },
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: [org, "tools"] });
      setOpen(false);
      toast.success("HTTP tool created (disabled). Enable it to make it assignable.");
    },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <Plus /> Add HTTP tool
        </Button>
      </DialogTrigger>
      <DialogContent
        title="Add HTTP tool"
        description="An allow-listed endpoint agents can call. Path parameters use {name}; non-GET calls always require approval."
      >
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            try {
              const parsed = JSON.parse(schema);
              setSchemaError(null);
              create.mutate(parsed);
            } catch {
              setSchemaError("Input schema must be valid JSON");
            }
          }}
        >
          <Field label="Name" htmlFor="ht-name" hint="Lowercase letters, numbers and underscores">
            <Input
              id="ht-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              pattern="[a-z][a-z0-9_]{1,63}"
              required
            />
          </Field>
          <Field label="Description (shown to the model)" htmlFor="ht-desc">
            <Input
              id="ht-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              required
            />
          </Field>
          <div className="grid gap-3 sm:grid-cols-[7rem_1fr]">
            <Field label="Method" htmlFor="ht-method">
              <NativeSelect
                id="ht-method"
                value={method}
                onChange={(e) => setMethod(e.target.value as "GET" | "POST")}
              >
                <option>GET</option>
                <option>POST</option>
              </NativeSelect>
            </Field>
            <Field label="URL" htmlFor="ht-url">
              <Input
                id="ht-url"
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://api.example.com/search"
                required
              />
            </Field>
          </div>
          <Field label="Input JSON schema" htmlFor="ht-schema" error={schemaError ?? undefined}>
            <Textarea
              id="ht-schema"
              rows={8}
              className="font-mono text-xs"
              value={schema}
              onChange={(e) => setSchema(e.target.value)}
            />
          </Field>
          <Button type="submit" loading={create.isPending}>
            Create tool
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function IntegrationsView() {
  const servers = useMcpServers();
  const tools = useTools();
  const http = tools.data?.filter((t) => t.kind === "http") ?? [];
  return (
    <>
      <PageHeader
        title="Integrations"
        description="External tools for agents. Discovered tools are disabled by default; enable them explicitly, then assign them per assistant."
        actions={
          <>
            <HttpToolDialog />
            <AddServerDialog />
          </>
        }
      />
      {(servers.isError || tools.isError) && <ErrorState error={servers.error ?? tools.error} />}
      {servers.isLoading && <Skeleton className="h-40" />}
      <div className="grid gap-4">
        {servers.data?.length === 0 && (
          <EmptyState
            icon={<Plug className="size-8" />}
            title="No MCP servers"
            description="Register a Model Context Protocol server (streamable HTTP) to discover its tools."
          />
        )}
        {servers.data?.map((s) => (
          <ServerCard
            key={s.id}
            server={s}
            tools={tools.data?.filter((t) => t.mcp_server_id === s.id) ?? []}
          />
        ))}
        {http.length > 0 && (
          <Card>
            <CardHeader>
              <CardTitle>HTTP tools</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <THead>
                  <tr>
                    <TH>Tool</TH>
                    <TH>Exposure</TH>
                    <TH>Approval</TH>
                    <TH />
                  </tr>
                </THead>
                <TBody>
                  {http.map((t) => (
                    <ToolRow key={t.id} tool={t} />
                  ))}
                </TBody>
              </Table>
            </CardContent>
          </Card>
        )}
      </div>
    </>
  );
}
