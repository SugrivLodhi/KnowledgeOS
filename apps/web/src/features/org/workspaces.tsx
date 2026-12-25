"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, UserPlus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { ErrorState, PageHeader, Skeleton } from "@/components/ui/feedback";
import { Field, Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { setCurrentWorkspace, useAuth, useCurrentWorkspace, useWorkspaces } from "@/lib/auth";
import { useOrgKey } from "@/lib/queries";
import type { Member, Workspace, WorkspaceMember, WorkspaceRole } from "@/lib/types";

function CreateWorkspace() {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const { orgId } = useAuth();
  const qc = useQueryClient();
  const create = useMutation({
    mutationFn: () => api<Workspace>("/workspaces", { method: "POST", body: { name, description } }),
    onSuccess: (ws) => {
      void qc.invalidateQueries({ queryKey: ["workspaces"] });
      if (orgId) setCurrentWorkspace(orgId, ws.id);
      setOpen(false);
      setName("");
      setDescription("");
      toast.success(`Workspace “${ws.name}” created`);
    },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <Plus /> New workspace
        </Button>
      </DialogTrigger>
      <DialogContent title="New workspace" description="Workspaces separate teams, knowledge and assistants.">
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) create.mutate();
          }}
        >
          <Field label="Name" htmlFor="ws-name">
            <Input
              id="ws-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={200}
            />
          </Field>
          <Field label="Description" htmlFor="ws-desc">
            <Input id="ws-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <Button type="submit" loading={create.isPending}>
            Create
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Members({ workspace }: { workspace: Workspace }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const canManage = workspace.my_role === "admin";
  const key = [org, "ws-members", workspace.id];
  const members = useQuery({
    queryKey: key,
    queryFn: () => api<WorkspaceMember[]>(`/workspaces/${workspace.id}/members`),
  });
  const orgMembers = useQuery({
    queryKey: [org, "org-members"],
    queryFn: () => api<Member[]>("/orgs/current/members"),
    enabled: canManage,
  });
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState<WorkspaceRole>("editor");
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const add = useMutation({
    mutationFn: () =>
      api(`/workspaces/${workspace.id}/members`, { method: "POST", body: { user_id: userId, role } }),
    onSuccess: () => {
      setUserId("");
      void refresh();
    },
  });
  const update = useMutation({
    mutationFn: (v: { userId: string; role: WorkspaceRole }) =>
      api(`/workspaces/${workspace.id}/members/${v.userId}`, { method: "PATCH", body: { role: v.role } }),
    onSuccess: () => void refresh(),
  });
  const remove = useMutation({
    mutationFn: (uid: string) => api(`/workspaces/${workspace.id}/members/${uid}`, { method: "DELETE" }),
    onSuccess: () => void refresh(),
  });
  const existing = new Set(members.data?.map((m) => m.user_id));
  return (
    <div className="grid gap-3">
      {members.isLoading && <Skeleton className="h-24" />}
      {members.data && (
        <Table>
          <THead>
            <tr>
              <TH>Member</TH>
              <TH>Role</TH>
              {canManage && <TH />}
            </tr>
          </THead>
          <TBody>
            {members.data.map((m) => (
              <TR key={m.user_id}>
                <TD>
                  <p className="font-medium">{m.full_name || m.email}</p>
                  <p className="text-xs text-muted-foreground">{m.email}</p>
                </TD>
                <TD>
                  {canManage ? (
                    <NativeSelect
                      value={m.role}
                      onChange={(e) =>
                        update.mutate({ userId: m.user_id, role: e.target.value as WorkspaceRole })
                      }
                      className="w-32"
                      aria-label={`Role for ${m.email}`}
                    >
                      <option value="admin">admin</option>
                      <option value="editor">editor</option>
                      <option value="viewer">viewer</option>
                    </NativeSelect>
                  ) : (
                    <Badge variant="secondary">{m.role}</Badge>
                  )}
                </TD>
                {canManage && (
                  <TD className="text-right">
                    <Button
                      size="icon"
                      variant="ghost"
                      aria-label={`Remove ${m.email}`}
                      onClick={() => remove.mutate(m.user_id)}
                    >
                      <Trash2 />
                    </Button>
                  </TD>
                )}
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      {canManage && (
        <div className="flex flex-wrap gap-2">
          <NativeSelect
            value={userId}
            onChange={(e) => setUserId(e.target.value)}
            className="max-w-xs"
            aria-label="Organization member"
          >
            <option value="">Add an organization member…</option>
            {orgMembers.data
              ?.filter((m) => !existing.has(m.user_id))
              .map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.email}
                </option>
              ))}
          </NativeSelect>
          <NativeSelect
            value={role}
            onChange={(e) => setRole(e.target.value as WorkspaceRole)}
            className="w-32"
            aria-label="Workspace role"
          >
            <option value="admin">admin</option>
            <option value="editor">editor</option>
            <option value="viewer">viewer</option>
          </NativeSelect>
          <Button variant="outline" disabled={!userId} onClick={() => add.mutate()} loading={add.isPending}>
            <UserPlus /> Add
          </Button>
        </div>
      )}
    </div>
  );
}

export function WorkspacesView() {
  const { can, orgId } = useAuth();
  const list = useWorkspaces();
  const { workspace: current } = useCurrentWorkspace();
  const [selected, setSelected] = useState<string | null>(null);
  const qc = useQueryClient();
  const ws = list.data?.find((w) => w.id === (selected ?? current?.id));
  const remove = useMutation({
    mutationFn: (id: string) => api(`/workspaces/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setSelected(null);
      void qc.invalidateQueries({ queryKey: ["workspaces"] });
    },
  });
  return (
    <>
      <PageHeader
        title="Workspaces"
        description="Each workspace has its own knowledge bases, assistants and members."
        actions={can("workspace:create") && <CreateWorkspace />}
      />
      {list.isError && <ErrorState error={list.error} />}
      <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
        <ul className="grid content-start gap-1">
          {list.data?.map((w) => (
            <li key={w.id}>
              <button
                onClick={() => setSelected(w.id)}
                className={`w-full rounded-md border px-3 py-2 text-left text-sm hover:bg-accent/50 ${ws?.id === w.id ? "border-primary bg-accent" : ""}`}
              >
                <span className="font-medium">{w.name}</span>
                <span className="block text-xs text-muted-foreground">
                  your role: {w.my_role ?? "org admin"}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {ws && (
          <Card>
            <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
              <div>
                <CardTitle>{ws.name}</CardTitle>
                <CardDescription>{ws.description || "No description"}</CardDescription>
              </div>
              <div className="flex gap-2">
                {orgId && current?.id !== ws.id && (
                  <Button size="sm" variant="outline" onClick={() => setCurrentWorkspace(orgId, ws.id)}>
                    Switch to this workspace
                  </Button>
                )}
                {ws.my_role === "admin" && (list.data?.length ?? 0) > 1 && (
                  <Button
                    size="sm"
                    variant="destructive"
                    loading={remove.isPending}
                    onClick={() =>
                      window.confirm(
                        `Delete workspace “${ws.name}” and all its knowledge bases and assistants?`,
                      ) && remove.mutate(ws.id)
                    }
                  >
                    <Trash2 /> Delete
                  </Button>
                )}
              </div>
            </CardHeader>
            <CardContent>
              <Members key={ws.id} workspace={ws} />
            </CardContent>
          </Card>
        )}
      </div>
    </>
  );
}
