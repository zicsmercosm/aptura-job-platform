"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useProjectScope } from "@/components/project-scope";
import { ReasonModal } from "@/components/reason-modal";
import { Badge, Button, Callout, Card, Empty, ErrorBox, PageHeader, PageSkeleton, Select } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type Assignment = { id: string; project_id: string; project_name: string | null; note: string; granted_at: string; granted_by: string | null;
  revoked_at: string | null; revoked_by: string | null; revoke_reason: string | null; active: boolean };
type OpsUser = { id: string; full_name: string; email: string; roles: string[]; is_admin: boolean; assignments: Assignment[];
  permissions: { id: string; permission: string; granted_at: string; granted_by: string | null; revoked_at: string | null; active: boolean }[] };

function UserCard({ u, projects, labels }: { u: OpsUser; projects: { id: string; name: string }[]; labels: Record<string, string> }) {
  const qc = useQueryClient();
  const [project, setProject] = useState("");
  const [revoking, setRevoking] = useState<Assignment | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["ops-team"] });
  const onError = (e: unknown) => toast.error((e as Error).message);
  const assign = useMutation({ mutationFn: () => post(`/admin/ops-users/${u.id}/assignments`, { project_id: project }),
    onSuccess: () => { setProject(""); refresh(); toast.success("Access granted"); }, onError: (e: unknown) => { refresh(); onError(e); } });
  const revoke = useMutation({ mutationFn: ({ id, reason }: { id: string; reason: string }) => post(`/admin/ops-assignments/${id}/revoke`, { reason }),
    // A refusal (already revoked by another admin) or a lost response reloads the page, so it shows current access.
    onSuccess: () => { setRevoking(null); refresh(); toast.success("Access revoked"); },
    onError: (e: unknown) => { setRevoking(null); refresh(); onError(e); } });
  const grant = useMutation({ mutationFn: (permission: string) => post(`/admin/ops-users/${u.id}/permissions`, { permission }),
    onSuccess: refresh, onError: (e: unknown) => { refresh(); onError(e); } });
  // Revokes the grant this page shows; if it was revoked and re-granted meanwhile the server refuses (grant_changed)
  // and the page reloads the current grants instead of revoking a grant the admin never saw.
  const drop = useMutation({ mutationFn: ({ permission, grantId }: { permission: string; grantId: string }) =>
      api(`/admin/ops-users/${u.id}/permissions/${permission}?grant_id=${encodeURIComponent(grantId)}`, { method: "DELETE" }),
    onSuccess: refresh, onError: (e: unknown) => { refresh(); onError(e); } });
  const active = u.assignments.filter((a) => a.active);
  const grants = new Map(u.permissions.filter((p) => p.active).map((p) => [p.permission, p.id]));
  const held = new Set(grants.keys());
  const available = projects.filter((p) => !active.some((a) => a.project_id === p.id));
  return (
    <Card data-testid={`ops-user-${u.email}`}>
      <div className="flex flex-wrap items-center gap-2">
        <p className="font-medium">{u.full_name}</p><span className="text-sm text-muted">{u.email}</span>
        {u.is_admin ? <Badge tone="info">Admin: every project</Badge> : active.length === 0 ? <Badge tone="warning">No projects</Badge> : null}
      </div>
      {!u.is_admin && <>
        <h3 className="mt-4 text-sm font-medium">Projects</h3>
        <ul className="mt-2 flex flex-wrap gap-2">
          {active.map((a) => (
            <li key={a.id} className="flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-sm">
              {a.project_name}
              <button type="button" className="text-xs text-danger hover:underline" onClick={() => setRevoking(a)} aria-label={`Revoke ${a.project_name} from ${u.full_name}`}>Revoke</button>
            </li>
          ))}
          {active.length === 0 && <li className="text-sm text-muted">Sees an empty state until assigned.</li>}
        </ul>
        <div className="mt-3 flex flex-wrap gap-2">
          <Select aria-label={`Project to assign to ${u.full_name}`} value={project} onChange={(e) => setProject(e.target.value)} className="w-64">
            <option value="">Add a project…</option>
            {available.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
          <Button size="sm" disabled={!project} loading={assign.isPending} onClick={() => assign.mutate()}>Assign</Button>
        </div>
        <h3 className="mt-4 text-sm font-medium">Platform permissions</h3>
        <ul className="mt-2 space-y-1.5">
          {Object.entries(labels).map(([perm, label]) => (
            <li key={perm} className="flex items-start gap-2 text-sm">
              <input id={`${u.id}-${perm}`} type="checkbox" className="mt-0.5" checked={held.has(perm)}
                disabled={grant.isPending || drop.isPending}
                onChange={(e) => (e.target.checked ? grant.mutate(perm) : drop.mutate({ permission: perm, grantId: grants.get(perm)! }))} />
              <label htmlFor={`${u.id}-${perm}`}><span className="font-mono text-xs">{perm}</span> <span className="text-muted">{label}</span></label>
            </li>
          ))}
        </ul>
        {u.assignments.some((a) => !a.active) && (
          <button type="button" className="mt-3 text-xs text-primary hover:underline" onClick={() => setShowHistory((s) => !s)} aria-expanded={showHistory}>
            {showHistory ? "Hide" : "Show"} assignment history
          </button>
        )}
        {showHistory && (
          <ul className="mt-2 space-y-1 text-xs text-muted">
            {u.assignments.map((a) => (
              <li key={a.id}>{a.project_name}: granted {dateTime(a.granted_at)}{a.granted_by ? ` by ${a.granted_by}` : ""}
                {a.revoked_at && <> · revoked {dateTime(a.revoked_at)}{a.revoked_by ? ` by ${a.revoked_by}` : ""} ({a.revoke_reason})</>}</li>
            ))}
          </ul>
        )}
      </>}
      <ReasonModal open={!!revoking} title={`Revoke ${revoking?.project_name ?? "project"} access`} confirm="Revoke access"
        loading={revoke.isPending} onClose={() => setRevoking(null)}
        onConfirm={(reason) => revoking && revoke.mutate({ id: revoking.id, reason })}>
        <p className="text-sm text-muted">{u.full_name} loses access on their next request. The assignment stays in the history.</p>
      </ReasonModal>
    </Card>
  );
}

export default function TeamAccessPage() {
  const { info } = useProjectScope();
  const team = useQuery({ queryKey: ["ops-team"], queryFn: () => api<{ users: OpsUser[]; permissions: Record<string, string> }>("/admin/ops-users"),
    enabled: !!info?.is_admin });
  if (info && !info.is_admin) return <Empty icon={ShieldCheck} title="Admins only">Ask an admin to change project access.</Empty>;
  if (team.isLoading || !info) return <PageSkeleton label="Loading team access" />;
  if (team.error) return <ErrorBox error={team.error} />;
  const users = team.data?.users ?? [];
  return (
    <div className="space-y-6">
      <PageHeader eyebrow={<span className="flex items-center gap-1.5"><KeyRound className="size-3.5" />Administration</span>}
        title="Team access" subtitle="Which projects each operations user manages, and which shared platform tasks they may do." />
      <Callout tone="info">Ops users see only the projects assigned here. Nobody gets every project by default. Revoking takes effect on the user&apos;s next request; history is kept.</Callout>
      <div className="space-y-4">
        {users.map((u) => <UserCard key={u.id} u={u} projects={info.projects} labels={team.data!.permissions} />)}
      </div>
    </div>
  );
}
