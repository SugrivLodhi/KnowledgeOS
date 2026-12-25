"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, PageHeader, PageSkeleton } from "@/components/ui/feedback";
import { Field, Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useOrgKey } from "@/lib/queries";
import type { Invitation, InvitationCreated, Member, Org, OrgRole } from "@/lib/types";
import { formatDate } from "@/lib/utils";

function OrgSettings({ org }: { org: Org }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const key = useOrgKey();
  const settings = org.settings as {
    conversation_retention_days?: number | null;
    memory_retention_days?: number | null;
  };
  const [name, setName] = useState(org.name);
  const [convDays, setConvDays] = useState(settings.conversation_retention_days?.toString() ?? "");
  const [memDays, setMemDays] = useState(settings.memory_retention_days?.toString() ?? "");
  const editable = can("org:update");
  const save = useMutation({
    mutationFn: () =>
      api<Org>("/orgs/current", {
        method: "PATCH",
        body: {
          name,
          settings: {
            conversation_retention_days: convDays ? Number(convDays) : null,
            memory_retention_days: memDays ? Number(memDays) : null,
          },
        },
      }),
    onSuccess: (o) => {
      toast.success("Organization updated");
      qc.setQueryData([key, "org"], o);
      void qc.invalidateQueries({ queryKey: ["me"] });
    },
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Organization</CardTitle>
        <CardDescription>Slug: {org.slug}</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Name" htmlFor="org-name">
            <Input
              id="org-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={!editable}
              required
            />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Conversation retention (days)"
              htmlFor="ret-conv"
              hint="Conversations inactive longer than this are deleted. Blank = keep."
            >
              <Input
                id="ret-conv"
                type="number"
                min={1}
                max={3650}
                value={convDays}
                onChange={(e) => setConvDays(e.target.value)}
                disabled={!editable}
              />
            </Field>
            <Field
              label="Memory retention (days)"
              htmlFor="ret-mem"
              hint="Long-term memories older than this are deleted. Blank = keep."
            >
              <Input
                id="ret-mem"
                type="number"
                min={1}
                max={3650}
                value={memDays}
                onChange={(e) => setMemDays(e.target.value)}
                disabled={!editable}
              />
            </Field>
          </div>
          {editable && (
            <Button type="submit" loading={save.isPending} className="justify-self-start">
              Save
            </Button>
          )}
        </form>
      </CardContent>
    </Card>
  );
}

function MembersCard() {
  const { can, me } = useAuth();
  const key = useOrgKey();
  const qc = useQueryClient();
  const manage = can("members:manage");
  const members = useQuery({
    queryKey: [key, "org-members"],
    queryFn: () => api<Member[]>("/orgs/current/members"),
  });
  const invites = useQuery({
    queryKey: [key, "invitations"],
    queryFn: () => api<Invitation[]>("/orgs/current/invitations"),
    enabled: manage,
  });
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<OrgRole>("member");
  const [link, setLink] = useState<string | null>(null);
  const invite = useMutation({
    mutationFn: () =>
      api<InvitationCreated>("/orgs/current/invitations", { method: "POST", body: { email, role } }),
    onSuccess: (inv) => {
      setEmail("");
      setLink(`${window.location.origin}/invite?token=${encodeURIComponent(inv.token)}`);
      void qc.invalidateQueries({ queryKey: [key, "invitations"] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/orgs/current/invitations/${id}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [key, "invitations"] }),
  });
  const setMemberRole = useMutation({
    mutationFn: (v: { userId: string; role: OrgRole }) =>
      api(`/orgs/current/members/${v.userId}`, { method: "PATCH", body: { role: v.role } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [key, "org-members"] }),
  });
  const removeMember = useMutation({
    mutationFn: (userId: string) => api(`/orgs/current/members/${userId}`, { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [key, "org-members"] }),
  });
  const roles: OrgRole[] = ["owner", "admin", "member", "viewer"];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Members</CardTitle>
        <CardDescription>
          Organization roles control administration; workspace roles control content.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {members.isError && <ErrorState error={members.error} />}
        <Table>
          <THead>
            <tr>
              <TH>Member</TH>
              <TH>Role</TH>
              <TH>Joined</TH>
              {manage && <TH />}
            </tr>
          </THead>
          <TBody>
            {members.data?.map((m) => (
              <TR key={m.user_id}>
                <TD>
                  <p className="font-medium">{m.full_name || m.email}</p>
                  <p className="text-xs text-muted-foreground">{m.email}</p>
                </TD>
                <TD>
                  {manage && m.user_id !== me?.user.id ? (
                    <NativeSelect
                      value={m.role}
                      onChange={(e) =>
                        setMemberRole.mutate({ userId: m.user_id, role: e.target.value as OrgRole })
                      }
                      className="w-32"
                      aria-label={`Role for ${m.email}`}
                    >
                      {roles.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </NativeSelect>
                  ) : (
                    <Badge variant="secondary">{m.role}</Badge>
                  )}
                </TD>
                <TD className="whitespace-nowrap text-muted-foreground">{formatDate(m.joined_at)}</TD>
                {manage && (
                  <TD className="text-right">
                    {m.user_id !== me?.user.id && (
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={`Remove ${m.email}`}
                        onClick={() =>
                          window.confirm(`Remove ${m.email} from the organization?`) &&
                          removeMember.mutate(m.user_id)
                        }
                      >
                        <Trash2 />
                      </Button>
                    )}
                  </TD>
                )}
              </TR>
            ))}
          </TBody>
        </Table>
        {manage && (
          <div className="grid gap-3 border-t pt-4">
            <h3 className="text-sm font-medium">Invite someone</h3>
            <form
              className="flex flex-wrap gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (email) invite.mutate();
              }}
            >
              <Input
                type="email"
                placeholder="name@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="max-w-xs"
                aria-label="Email to invite"
                required
              />
              <NativeSelect
                value={role}
                onChange={(e) => setRole(e.target.value as OrgRole)}
                className="w-32"
                aria-label="Role"
              >
                {roles.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </NativeSelect>
              <Button type="submit" loading={invite.isPending}>
                Create invitation
              </Button>
            </form>
            {link && (
              <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 p-2 text-xs">
                <span className="min-w-0 flex-1 truncate font-mono" data-testid="invite-link">
                  {link}
                </span>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    void navigator.clipboard.writeText(link);
                    toast.success("Invitation link copied");
                  }}
                >
                  <Copy /> Copy
                </Button>
                <p className="w-full text-muted-foreground">
                  Share this link with the invitee. It is shown only once and expires in 7 days.
                </p>
              </div>
            )}
            {!!invites.data?.filter((i) => !i.accepted_at).length && (
              <ul className="grid gap-1 text-sm">
                {invites.data
                  .filter((i) => !i.accepted_at)
                  .map((i) => (
                    <li
                      key={i.id}
                      className="flex items-center justify-between rounded-md border px-3 py-1.5"
                    >
                      <span>
                        {i.email}{" "}
                        <span className="text-muted-foreground">
                          · {i.role} · expires {formatDate(i.expires_at)}
                        </span>
                      </span>
                      <Button size="sm" variant="ghost" onClick={() => revoke.mutate(i.id)}>
                        Revoke
                      </Button>
                    </li>
                  ))}
              </ul>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function SettingsView() {
  const key = useOrgKey();
  const org = useQuery({ queryKey: [key, "org"], queryFn: () => api<Org>("/orgs/current") });
  if (org.isError) return <ErrorState error={org.error} />;
  if (!org.data) return <PageSkeleton />;
  return (
    <>
      <PageHeader title="Settings" description="Organization profile, data retention and membership." />
      <div className="grid gap-6">
        <OrgSettings key={org.data.id + org.data.name} org={org.data} />
        <MembersCard />
      </div>
    </>
  );
}
